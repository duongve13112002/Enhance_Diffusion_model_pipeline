"""Prompt-text to reference-image channel: digest, fusion, refusals (T-VL-EMBED, decision 558).

Evidence class: ``unit`` with Hypothesis properties. The records are labelled doubles; no model or
image is involved. The channel only re-scores records; every gate sits downstream and is covered by
the auto-bundle suites.
"""

from __future__ import annotations

import math
from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.reference_image_channel import (
    ImageChannelError,
    ImageChannelThresholds,
    apply_image_channel,
    image_channel_digest,
)
from image_correction.reference_retrieval import ScoredRetrievalRecord
from tests.unit.auto_reference_doubles import Ref, _record, _scored

DIGEST = "a" * 64


def _thresholds(**updates: object) -> ImageChannelThresholds:
    values: dict[str, object] = {
        "top_k": 2,
        "min_cosine": 0.3,
        "rrf_k": 60,
        "text_weight": 1.0,
        "image_weight": 1.0,
        "image_channel_sha256": DIGEST,
    }
    values.update(updates)
    return ImageChannelThresholds(**values)  # type: ignore[arg-type]


def _with_image(name: str, raw: float, image: tuple[float, ...] | None) -> ScoredRetrievalRecord:
    record, _data, _evidence = _record(Ref(record_id=name, raw=raw))
    scored = _scored(record, Ref(record_id=name, raw=raw))
    if image is None:
        return scored
    return replace(scored, record=record.model_copy(update={"image_vector": image}))


def _by_id(result: tuple[ScoredRetrievalRecord, ...]) -> dict[str, ScoredRetrievalRecord]:
    return {item.record.record_id: item for item in result}


def test_digest_is_order_independent_and_binds_every_input() -> None:
    base = {
        "identity_sha256": "1" * 64,
        "image_max_soft_tokens": 1280,
        "assets": [("r1", "b" * 64), ("r2", "c" * 64)],
    }
    first = image_channel_digest(**base)  # type: ignore[arg-type]
    assert first == image_channel_digest(
        **{**base, "assets": list(reversed(base["assets"]))}  # type: ignore[arg-type]
    )
    for change in (
        {"identity_sha256": "2" * 64},
        {"image_max_soft_tokens": 1281},
        {"assets": [("r1", "b" * 64), ("r2", "d" * 64)]},
        {"assets": [("r1", "b" * 64)]},
        {"assets": [("r1", "b" * 64), ("r3", "c" * 64)]},
    ):
        assert image_channel_digest(**{**base, **change}) != first  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "assets", [[], [("r1", "a" * 64), ("r1", "b" * 64)]], ids=["empty", "duplicate-record"]
)
def test_digest_refuses_missing_or_duplicate_records(assets: list[tuple[str, str]]) -> None:
    with pytest.raises(ImageChannelError):
        image_channel_digest(identity_sha256="1" * 64, image_max_soft_tokens=1, assets=assets)


def test_a_cosine_equal_to_the_floor_is_eligible() -> None:
    exact = _with_image("exact", 0.1, (1.0, 0.0, 0.0))
    result = _by_id(apply_image_channel([exact], (1.0, 0.0, 0.0), _thresholds(min_cosine=1.0)))
    assert result["exact"].image_cosine == 1.0 and result["exact"].image_eligible


def test_image_hit_joins_the_pool_and_only_cosine_clearing_hits_are_eligible() -> None:
    near = _with_image("near", 0.1, (1.0, 0.0, 0.0))
    far = _with_image("far", 0.9, (0.0, 1.0, 0.0))
    plain = _with_image("plain", 0.8, None)
    result = _by_id(apply_image_channel([near, far, plain], (1.0, 0.0, 0.0), _thresholds()))
    assert result["near"].image_rank == 1 and result["near"].image_eligible
    assert result["far"].image_rank == 2 and not result["far"].image_eligible
    assert result["plain"].image_rank is None and result["plain"].image_cosine is None
    assert not result["plain"].image_eligible
    # The text-weak but image-near record is lifted above the text-only record.
    assert result["near"].fusion_score > result["plain"].fusion_score
    assert all(0.0 < item.fusion_score <= 1.0 for item in result.values())


def test_top_k_bounds_the_image_hits() -> None:
    items = [_with_image(f"r{i}", 0.5, (1.0, i / 10.0, 0.0)) for i in range(4)]
    result = apply_image_channel(items, (1.0, 0.0, 0.0), _thresholds(top_k=2))
    assert sorted(item.image_rank for item in result if item.image_rank) == [1, 2]
    assert sum(item.image_cosine is not None for item in result) == 4


def test_record_without_image_keeps_only_its_text_term() -> None:
    only = _with_image("only", 0.5, None)
    (result,) = apply_image_channel([only], (1.0, 0.0, 0.0), _thresholds())
    assert result.fusion_score == pytest.approx(0.5)  # 1/61 over (1+1)/61
    assert result.image_cosine is None and result.image_rank is None


def test_image_weight_changes_the_selection() -> None:
    a = _with_image("a", 0.9, (0.0, 1.0, 0.0))
    b = _with_image("b", 0.1, (1.0, 0.0, 0.0))
    low = _by_id(apply_image_channel([a, b], (1.0, 0.0, 0.0), _thresholds(image_weight=0.01)))
    high = _by_id(apply_image_channel([a, b], (1.0, 0.0, 0.0), _thresholds(image_weight=50.0)))
    assert low["a"].fusion_score > low["b"].fusion_score
    assert high["b"].fusion_score > high["a"].fusion_score


def test_mismatched_or_zero_vectors_are_refused() -> None:
    item = _with_image("r", 0.5, (1.0, 0.0, 0.0))
    with pytest.raises(ImageChannelError):
        apply_image_channel([item], (1.0, 0.0), _thresholds())
    with pytest.raises(ImageChannelError):
        apply_image_channel([item], (0.0, 0.0, 0.0), _thresholds())


@pytest.mark.parametrize(
    "update",
    [
        {"top_k": 0},
        {"rrf_k": 0},
        {"text_weight": 0.0},
        {"image_weight": -1.0},
        {"image_weight": math.inf},
        {"min_cosine": 1.5},
        {"min_cosine": float("nan")},
        {"image_channel_sha256": "xyz"},
        {"top_k": 2.0},
    ],
)
def test_thresholds_refuse_invalid_values(update: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _thresholds(**update)


def test_thresholds_refuse_a_missing_or_extra_field() -> None:
    with pytest.raises(ValidationError):
        ImageChannelThresholds(top_k=2)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        _thresholds(extra=1)


_finite = st.floats(min_value=-1.0, max_value=1.0, allow_nan=False)
_vectors = st.tuples(_finite, _finite, _finite).filter(
    lambda v: math.sqrt(sum(x * x for x in v)) > 1e-3
)


@given(
    raws=st.lists(_finite, min_size=1, max_size=6),
    images=st.lists(st.one_of(st.none(), _vectors), min_size=6, max_size=6),
    query=_vectors,
    top_k=st.integers(min_value=1, max_value=6),
    image_weight=st.floats(min_value=0.01, max_value=100.0),
    min_cosine=_finite,
    data=st.data(),
)
def test_fusion_invariants(
    raws: list[float],
    images: list[tuple[float, ...] | None],
    query: tuple[float, ...],
    top_k: int,
    image_weight: float,
    min_cosine: float,
    data: st.DataObject,
) -> None:
    items = [_with_image(f"r{i}", raw, images[i]) for i, raw in enumerate(raws)]
    thresholds = _thresholds(top_k=top_k, image_weight=image_weight, min_cosine=min_cosine)
    result = _by_id(apply_image_channel(items, query, thresholds))
    shuffled = list(items)
    data.draw(st.randoms(use_true_random=False)).shuffle(shuffled)
    again = _by_id(apply_image_channel(shuffled, query, thresholds))
    assert {k: v.fusion_score for k, v in result.items()} == {
        k: v.fusion_score for k, v in again.items()
    }
    assert sum(item.image_rank is not None for item in result.values()) <= top_k
    for item in result.values():
        assert 0.0 < item.fusion_score <= 1.0
        if item.image_eligible:
            assert item.image_rank is not None and item.image_rank <= top_k
            assert item.image_cosine is not None and item.image_cosine >= min_cosine
        if item.record.image_vector is None:
            assert item.image_rank is None and not item.image_eligible
